"""Expansion reader boundaries and installed-source cross-checks."""
import json
import os
import struct
from pathlib import Path
from zipfile import ZipFile

import numpy as np
import pytest

from mounts.sdk.core import package, paths
from mounts.sdk.core.decl.decltext import parse, unquote
from mounts.sdk.core.sources import SourceError
from mounts.doom3.doom3 import actor_rig, bfg, enemies, expansions, finishers, md5, read
from mounts.doom3.doom3.source import SOURCE
from mounts.sdk.doom2016.anim import decltree as web
from mounts.sdk.local_paths import resolve_local_path


def test_coop_chainsaw_prices():
    from tools.daemon.inspector.chainsaw import MONSTER, price

    prices = {}
    for pkg in package.load_mod("doom3-demons").packages:
        fuel = pkg.target.get("chainsaw_fuel", 1)
        bits = MONSTER[finishers.FUEL_CLASSES[fuel].removeprefix("AI_MONSTER_")]
        assert not bits & 0x18600
        assert price(bits, 100, 100) == fuel
        assert price(bits, 10, 100) == 1
        if fuel > 1:
            prices[pkg.target["slug"]] = fuel
    assert prices == {"bruiser": 3, "hunter_helltime": 10, "hunter_berserk": 10, "hunter_invul": 10,
                      "maledict": 10, "guardian_lost_mission": 10}


def test_resource_offsets_and_binary_lengths(tmp_path):
    name = b"Def\\Unit.DEF"
    toc = struct.pack(">I", 1) + struct.pack("<I", len(name)) + name + struct.pack(">II", 12, 3)
    header = struct.pack(">III", 0xD000000D, 15, len(toc))
    path = tmp_path / "fixture.resources"
    path.write_bytes(header + b"abc" + toc)
    assert bfg.directory(path)["def/unit.def"].read() == b"abc"
    for bad in (header + b"abc" + toc[:-1], header + b"abc" + toc[:-1] + b"\x04",
                bytes(12), header + b"abc" + toc[:4] + bytes.fromhex("ffffffff") + toc[8:]):
        path.write_bytes(bad)
        with pytest.raises(ValueError):
            bfg.directory(path)
    for decoder in bfg.mesh, bfg.animation, bfg.image:
        with pytest.raises(ValueError):
            decoder(bytes(64))


def test_pc_bc1_image():
    header = struct.pack(">Q4s6I5I", 0, b"\nMIB", 1, 7, 0, 4, 4, 1, 0, 0, 4, 4, 8)
    red = struct.pack("<HHI", 0xf800, 0, 0)
    assert bfg.image(header + red).getpixel((1, 2)) == (255, 0, 0, 255)
    for data in (header, header + red + b"x", header[:-1] + b"\x07" + red):
        with pytest.raises(ValueError):
            bfg.image(data)


def test_expansion_overlay_is_opt_in(tmp_path):
    for campaign in "base", "d3xp":
        (tmp_path / campaign).mkdir()
        with ZipFile(tmp_path / campaign / "pak000.pk4", "w") as z:
            z.writestr("Def/Unit.def", campaign)
    with read.Mount(tmp_path) as retail, read.Mount(tmp_path, expansion=True) as roe:
        assert roe.text("def/unit.def") == "d3xp"
        assert roe.archive("def/unit.def") == "d3xp/pak000.pk4"
        assert retail.text("def/unit.def") == "base"


def installed(campaign):
    try:
        root = SOURCE.locate()
        if campaign == "d3le" and not (Path(resolve_local_path("DOOM3_BFG_INSTALL")) / "base/_common.resources").is_file():
            pytest.skip("Lost Mission archives unavailable")
    except (SourceError, KeyError, FileNotFoundError) as exc:
        pytest.skip(str(exc))
    if campaign == "d3xp" and not (root / "d3xp/pak000.pk4").is_file():
        pytest.skip("Resurrection of Evil unavailable")
    return root


@pytest.mark.parametrize("campaign, excluded", [
    ("d3xp", {"dummy_target", "demon_hellknight", "demon_imp_d3xp", "demon_pinky",
              "demon_wraith_d3xp", "flying_forgotten2", "flying_lostsoul2", "zombie_zfem2"}),
    ("d3le", {"boss_guardian2_spawner", "demon_pinky_pipes", "zombie_hazmat_exis"}),
])
def test_all_expansion_definitions_accounted_for(campaign, excluded):
    pkgs = [p for p in package.load_mod("doom3-demons").packages if p.source.get("campaign") == campaign]
    with expansions.mount_for(installed(campaign), campaign) as mount:
        defs = set()
        for name in mount.names:
            if name.endswith(".def") and (name.startswith("def/d3le-") if campaign == "d3le"
                                          else mount.archive(name).startswith("d3xp/")):
                defs.update(k for k, _ in read.blocks(read.uncomment(mount.text(name)), "entityDef")
                            if k.startswith("monster_"))
        assert defs - {"monster_" + k for k in excluded} == {p.source["entity"] for p in pkgs}
        result = enemies.qualify(mount, packages=pkgs)
        assert not result["issues"]
        assert set(result["members"]) == {p.target["slug"] for p in pkgs}
        if campaign == "d3xp":
            rows = result["members"]
            assert rows["zombie_hellgrowth"]["body"]["reconstructed_with"].endswith(".lwo")
            assert rows["zombie_hellgrowth"]["body"]["draws"] == 2
            assert rows["maledict"]["total_joints"] == 129
            assert rows["bruiser"]["body"]["clips"] == 22


def test_maledict_thorax_tracks_the_actor_instead_of_the_campaign_spline():
    with read.Mount(installed("d3xp"), expansion=True) as mount:
        model = enemies.Catalog(mount).model("monster_boss_d3xp_maledict")
        raw = {k: mount.motion(v.path) for k, v in model.anims.items()}
        assert raw["perch"].bounds[0, 0, 0] > 3000
        mesh, clips = actor_rig.upright(mount.mesh(model.mesh), raw)
        mesh, clips = actor_rig.arena_flight(mesh, clips)
        chest = mesh.joints.index("Chest1")
        for clip in clips.values():
            for f in (0, len(clip.positions)//2, -1):
                _, t = md5._model_pose(mesh.parents, clip.rotations[f], clip.positions[f])
                np.testing.assert_allclose(t[chest], [0, 0, 60], atol=.0001)
                assert (clip.bounds[f, 0] <= t[chest]).all() and (t[chest] <= clip.bounds[f, 1]).all()


def test_cooked_guardian_matches_retail_skeleton_and_takes():
    root = installed("d3le")
    anims = images = meshes = 0
    with read.Mount(root) as base, expansions.mount_for(root, "d3le") as lost:
        for name in lost.binary:
            if "/guardian/" not in name:
                continue
            if name.endswith(".bimage"):
                assert min(bfg.image(lost.read(name)).size) > 0
                images += 1
            elif name.endswith(".md5anim") and name in base.members:
                cooked, text = lost.motion(name), base.motion(name)
                assert cooked.joints == text.joints and cooked.parents == text.parents
                np.testing.assert_allclose(cooked.positions, text.positions, atol=1e-6)
                np.testing.assert_allclose(cooked.rotations, text.rotations, atol=1e-5)
                anims += 1
            elif name.endswith(".md5mesh") and name in base.members:
                cooked, text = lost.mesh(name), base.mesh(name)
                assert cooked.joints == text.joints and cooked.parents == text.parents
                np.testing.assert_allclose(cooked.positions, text.positions, atol=2e-5)
                assert np.min(abs((cooked.rotations * text.rotations).sum(axis=-1))) > .999999
                meshes += 1
    assert meshes and anims >= 17 and images >= 7


def test_pack_native_sync_and_source_frames():
    folder = Path(os.environ.get("DOOMFORGE_TEST_D3_ENEMIES", paths.mods("doom3-demons")))
    receipt = folder.with_name(folder.name + ".emit.json")
    if not receipt.is_file():
        pytest.skip("Emit doom3-demons to check actor and observer tracks")
    rows = json.loads(receipt.read_bytes())["members"]
    dlc = {v["slug"]: v for v in rows.values() if v.get("campaign", "base") != "base"}
    assert len(dlc) == 18
    assert [3, 8, 15, 20] in [a.get("frames") for a in dlc["bruiser"]["actions"]]
    assert dlc["maledict"]["flight"] and dlc["maledict"]["helper"] == "entities/maledict_summon"
    guardian = dlc["guardian_lost_mission"]
    assert not guardian["helper"] and [11, 17, 23, 29] in [a.get("frames") for a in guardian["actions"]]
    assert dlc["hunter_invul"]["shield"]
    for slug, row in dlc.items():
        actor = parse((folder / f"entities/{slug}.decl").read_text())
        graph_path = unquote(actor.scalar("edit", "goreComponent", "goreGraph"))
        assert "genericFullBodyGibNames" not in (folder / (graph_path + ".decl")).read_text()
        points_path = unquote(actor.scalar("edit", "targetingDecl"))
        target = parse((folder / (points_path + ".decl")).read_text())
        assert target.scalar("edit", "targetDisplayName") is None
        props = (folder / f"meshes/{slug}/body.md6.decl").read_text()
        for i in (0, 1):
            point = target.find("edit", "targetPoints", f"item[{i}]")
            assert "AIM_TARGET_TYPE_SYNC_MELEE" in point.scalar("targetType")
            assert "tag " + point.scalar("tagName") in props
        for sync_tag in ("sync_front", "sync_back", "sync_left", "sync_right"):
            assert f'tag "{sync_tag}"' in props
        entity, sync, glory, saw = row["sync"]
        cast = parse((folder / (entity+".decl")).read_text())
        for key in ("participants", "thirdPersonParticipants"):
            parts = cast.find("edit", key)
            assert unquote(parts.scalar("item[1]", "entityDef")) == "entities/" + slug
            assert unquote(parts.scalar("item[2]", "entityDef")) == "gore/player/mp_chainsaw"
        assert "SYNCFILTER_STAGGER_STATE_1 SYNCFILTER_STAGGER_STATE_2" in (folder / (glory+".decl")).read_text()
        graph = (folder / f"decls/aipaingraph/{slug}.decl").read_text()
        assert f"decls/animweb/{slug}/falter/pain" in graph and "/baron/" not in graph
        body = web.parse_text((folder / f"decls/animweb/{slug}.decl").read_text())
        assert body.find("subWebs").find("subWeb", "falter").find("node", "pain")
        assert "chainsaw_mp_base" in (folder / (saw+".decl")).read_text()
        text = (folder / (sync+".decl")).read_text()
        assert "thirdPerson_target" in text and "/monsters/zombie/" not in text
        model = web.parse_text((folder / f"meshes/{slug}/body.md6.decl").read_text())
        events = [a for a in model.find("events").all("anim") if "/sync_" in a.name]
        assert len(events) == 4
        for anim in events:
            assert len(anim.all("event")) > 0
            assert sum(e.name == "ae_kill" for e in anim.all("event")) == 1
            assert not anim.find("event", "ae_hideRenderModel")
            assert (folder / anim.name.replace(".md6anim", ".bmd6anim")).is_file()


@pytest.mark.parametrize("color,x", [(1, 180), (0, 82)])
def test_bfg_normal_channel_selection_and_reconstructed_z(color, x):
    # BC3 constant block. RGB565 red=10 and green=32, alpha=180.
    header = struct.pack(">Q4s6I", 0, b"\nMIB", 1, 8, color, 4, 4, 1)
    block = bytes([180]) + bytes(7) + struct.pack("<HHI", (10 << 11) | (32 << 5), 0, 0)
    raw = header + struct.pack(">5I", 0, 0, 4, 4, 16) + block
    rgb = np.asarray(bfg.image(raw, normal=True))[..., :3]
    assert np.all(rgb == [x, 130, round((127**2-(x-128)**2-4)**.5)+128])
