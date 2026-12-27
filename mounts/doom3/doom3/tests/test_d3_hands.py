"""Anatomical controls plus the complete on-disk, mounted player/weapon split."""
from collections import Counter
from dataclasses import replace
import json
from pathlib import Path
import subprocess

import numpy as np
import pytest

from mounts.sdk.core import package, paths, sources
from mounts.doom3.doom3 import marine, md5, models, poses, read, skin_check, verify
from mounts.doom3.doom3.source import SOURCE
from mounts.sdk.doom2016.anim.anim_tracks import sample
from mounts.sdk.doom2016.model import skeleton_edit
from mounts.sdk.doom2016.modfolder import modjson
from mounts.sdk.doom2016.model.fragments import quat_matrix
from mounts.sdk.doom2016.weapon import retarget, view
from mounts.sdk.local_paths import resolve_local_path
from mounts.sdk.doom2016.model.md6_codec import parse_mesh


def test_anatomical_frames_and_half_turns():
    for axis in np.eye(3):
        matrix = 2 * np.outer(axis, axis) - np.eye(3)
        np.testing.assert_allclose(quat_matrix(retarget.quaternions(matrix)), matrix)
    frame = retarget.basis(np.array([2., 1., 4.]), np.array([.5, 3., 2.]))
    np.testing.assert_allclose(frame.T @ frame, np.eye(3), atol=1e-12)
    assert np.linalg.det(frame) == pytest.approx(1)
    with pytest.raises(ValueError, match="degenerate"):
        retarget.basis(np.ones(3), np.ones(3))


@pytest.fixture(scope="module")
def arsenal():
    doom = resolve_local_path("DOOM_INSTALL")
    if not doom or not (Path(doom) / "base").is_dir():
        pytest.skip("DOOM 2016 stock hands required")
    try:
        install = SOURCE.locate()
    except sources.SourceError as exc:
        pytest.skip(str(exc))
    target = package.build_target("doom3-weapons")
    with paths.work_directory() as tmp, read.Mount(install, "d3xp") as mount:
        folder = tmp / target.id
        SOURCE.emit_full(target, folder)
        report = json.loads(folder.with_suffix(".emit.json").read_text())
        stock, carrier, _ = view.stock_hands(doom)
        yield target, mount, folder, report, stock, carrier


@pytest.mark.mounted
@pytest.mark.slow
def test_low_idle_grips_fit_widescreen_without_moving_pickups(arsenal):
    _, mount, _, report, _, _ = arsenal
    # Check idle palms (the saw's rigid left arm is attached to boo).
    for name, joints in (("fists", ("Lhand", "Rhand")), ("chainsaw", ("boo",)),
                         ("flashlight", ("Rhand",)), ("handgrenade", ("Rhand",))):
        source = read.weapon(mount, "weapon_" + name)
        framed = models.frame_view(mount, source)
        assert framed.world is source.world
        offset = report["members"]["doom3-" + name]["offset"]
        assert tuple(offset) == framed.view.offset
        mesh = md5.read_mesh(mount.text(source.view.mesh))
        idle = md5.read_anim(mount.text(source.view.first("idle").path))
        motion = md5._placed(mesh, idle, offset, None)
        _, pos = md5._model_pose(motion.parents, motion.rotations[0], motion.positions[0])
        for joint in joints:
            x, y, z = pos[motion.joints.index(joint)]
            assert abs(y) < .9 * x and abs(z) < .5 * x, (name, joint, x, y, z)


@pytest.mark.mounted
@pytest.mark.slow
def test_arsenal_player_hud_and_publishers(arsenal):
    target, _, folder, *_ = arsenal
    meta = modjson.read_sources(folder)
    assert modjson.read_existing(folder) == {
        "name": meta["name"], "description": meta["description"], "snapmap-plus": {"salt": meta["snapmap-plus"]["salt"]}}
    assert [row["id"] for row in meta["player_huds"]] == ["doom3_visor"]
    assert [row["id"] for row in meta["crosshairs"]] == ["doom3_combat"]
    assert len(meta["fonts"]) == 4
    if not paths.lua_host().is_file():
        pytest.skip("Build the Lua 5.4 test host")
    subprocess.run([paths.lua_host(), Path(__file__).with_name("telemetry.lua"),
                    *(pkg.target["tile"] for pkg in target.packages)], cwd=folder, check=True)


@pytest.mark.mounted
@pytest.mark.slow
def test_every_weapon_and_all_emitted_hands(arsenal):
    target, mount, folder, report, stock, carrier = arsenal
    assert not carrier.hidden_tracks and replace(carrier, custom_hands_only=True).hidden_tracks
    assert len(list((folder / "scripts").glob("*.lua"))) == 15
    totals, findings = Counter(), []
    for pkg in target.packages:
        row = report["members"][pkg.id]
        tile = row["tile"]
        totals["source"] += len(row["surfaces"])
        totals["arm"] += sum(s["arm"] for s in row["surfaces"])
        totals["cards"] += len(row["conditional"])
        mesh = parse_mesh((folder / f"meshes/{tile}/view.bmd6model").read_bytes())
        if tile == "d3_fists":
            assert not mesh.meshes
            assert 'prop "meshes/d3_fists/world.md6"' in (folder / "meshes/d3_fists/body.md6.decl").read_text()
            assert 'mesh "meshes/d3_fists/view.md6mesh"' in (folder / "meshes/d3_fists/world.md6.decl").read_text()
            assert "meshes/d3_fists/body.md6" in modjson.read_sources(folder)["attachment_tags"]
        else:
            assert sum(len(d.indices) for d in mesh.meshes) > 0
        result = verify._check_member(mount, folder, pkg, report["salt"], row, report["materials"],
                                      stock, carrier, totals, findings)
        controls = result["hands"]
        assert controls["source_wrists"] + controls["parked_wrists"] == 2 * controls["frames"]
        assert controls["source_wrists"] == controls["frames"] * (
            0 if tile == "d3_chaingun" else 1 if tile in ("d3_flashlight", "d3_bfg", "d3_soulcube") else 2)
        assert controls["max_wrist_error"] < .01 and controls["max_wrist_degrees"] < .5
        assert controls["min_segment_dot"] > .99 and controls["min_finger_dot"] > .99
        # Leave at least half the Marine's eye-to-shoulder gap for armor
        # throughout idle, including the two former corner intrusions.
        side = {"d3_machinegun": "left", "d3_handgrenade": "right"}.get(tile)
        if side:
            assert controls["idle_clearance"][side] > 4.5, tile
        totals["hands"] += controls["clips"]
    assert findings == []
    assert (totals["source"], totals["arm"], totals["cards"]) == (94, 16, 29)
    assert totals["hands"] == len(list(folder.rglob("*_hands.bmd6anim")))
    for key, value in (("max_wrist_error", .01), ("min_finger_dot", -1), ("max_reach", 1)):
        with pytest.raises(ValueError, match=key):
            poses.check_hands({**controls, key: value}, tile)


@pytest.mark.mounted
@pytest.mark.slow
def test_skin_meshes_and_attachments(arsenal):
    _, mount, folder, report, stock, _ = arsenal
    assert modjson.read_sources(folder)["player_skins"] == [{
        "id": "doom3_marine", "name": "DOOM 3 Marine",
        "description": "UAC Mars City marine armor and bare arms from DOOM 3.",
        "first_person": "meshes/skins/doom3_marine/fp_hands.md6",
        "third_person": "entities/skins/doom3_marine/tp_body", "fallback": "default"}]
    result = skin_check.check(mount, folder, stock, report)
    for stem, stats in result.items():
        assert (stats["joints"], stats["crc"], stats["max_influences"]) == (91, 8090, 4)
        assert (stats["props"], stats["vertices"], stats["triangles"], stats["draws"]) == (
            (68, 740, 1224, 1) if stem == "fp_hands" else (56, 1192, 1850, 2))
    assert result["tp_body"]["bounds"][0][2] == pytest.approx(0, abs=.01)
    assert not list((folder / "meshes/skins").rglob("*.bmd6skl"))


@pytest.mark.mounted
@pytest.mark.slow
def test_stock_player_bind_profiles(arsenal):
    _, _, _, _, stock, _ = arsenal
    raw = stock.read(view.STOCK_HANDS)
    player = retarget.PlayerRig(raw)
    for model, filename in ((marine.FP, "arms.md6skl"), (marine.TP, "mp.md6skl")):
        mesh = marine.stock_def(stock, model).find("init").find("mesh").name
        path = parse_mesh(stock.read(mesh)).skeleton_name.decode()
        assert path == view.STOCK_HANDS.replace("marine.md6skl", filename)
        source = stock.read(path)
        assert skeleton_edit.joint_table(source) == skeleton_edit.joint_table(raw)
        other = retarget.PlayerRig(source)
        changed = {name for name, i in player.index.items()
                   if not np.allclose(player.inverse[i], other.inverse[i], atol=1e-5, rtol=0)}
        expected = {side + part for side in ("left", "right") for part in ("upleg", "leg", "foot", "toebase")}
        assert changed == (expected if model == marine.FP else set())


@pytest.mark.mounted
@pytest.mark.slow
def test_skin_rejects_invalid_draw_palette(arsenal):
    _, _, folder, _, _, _ = arsenal
    mesh = parse_mesh((folder / (marine.BASE + "fp_hands.bmd6model")).read_bytes())
    draw = mesh.meshes[0]
    remap = np.frombuffer(mesh.joint_remap, "u1").copy()
    remap[draw.joint_offset + draw.verts[28]] = 91
    with pytest.raises(ValueError, match="Invalid player joint"):
        skin_check._palette(draw, remap, 91)
    with pytest.raises(ValueError, match="Invalid draw palette"):
        skin_check._palette(replace(draw, num_joints=0), remap, 91)
    broken = bytearray(draw.verts)
    broken[23] = broken[27] = 255
    with pytest.raises(ValueError, match="Invalid player weights"):
        skin_check._palette(replace(draw, verts=bytes(broken)), np.frombuffer(mesh.joint_remap, "u1"), 91)


@pytest.mark.mounted
@pytest.mark.slow
def test_extreme_shoulder_distances_keep_the_grip(arsenal):
    _, _, _, _, stock, carrier = arsenal
    retargeter = retarget.HandsPoseRetargeter(stock.read(view.STOCK_HANDS), carrier, {}, None, None)
    player = retargeter.player
    arm, ids, job = player.arms["right"], player.rigs["right"], player.jobs["right"]
    wrists = np.tile([12., -3., -4.], (3, 1))
    shoulder = wrists - np.array([[0., 0., 0.], [.05, 0., 0.], [100., 0., 0.]])
    grip = retarget.Grip(shoulder, wrists + [-6, 0, -6], wrists,
                         np.broadcast_to(np.eye(3), (3, len(arm.joints), 3, 3)))
    output = retargeter.clip({"right": grip}, carrier.stationary(3, 30))
    camera = player.index["camera"]
    for i, (r, t) in enumerate(sample(output)):
        wrist = quat_matrix(r[carrier.joint]) @ t[ids["target"]] + t[carrier.joint]
        np.testing.assert_allclose(wrist, player.positions[camera] + player.rotations[camera] @ wrists[i],
                                   atol=.01)
        distance = np.linalg.norm(wrist - t[ids["root"]])
        assert abs(job[15] - job[16]) < distance < .981 * sum(job[15:17])
