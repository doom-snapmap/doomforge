"""Reader controls, independent retail values, packaging, and gate failure controls."""
from pathlib import Path
import json
from zipfile import ZipFile

import pytest

from mounts.sdk.core import package, paths, sources
from mounts.doom3.doom3 import emit, models, poses, read, verify
from mounts.doom3.doom3.source import SOURCE
from mounts.sdk.doom2016.weapon import family
from mounts.sdk.local_paths import sdk_lua


def test_ordered_pk4_overlay(tmp_path):
    base = tmp_path / "base"
    base.mkdir()
    for filename, member, value in [("pak001.pk4", "DEF/Mixed.def", "old"),
                                    ("pak009.pk4", "def/mixed.def", "patch"),
                                    ("extra.pk4", "def/mixed.def", "mod")]:
        with ZipFile(base / filename, "w") as archive:
            archive.writestr(member, value)
    with read.Mount(tmp_path) as mount:
        assert mount.names == ("def/mixed.def",)
        assert mount.text("DEF\\MIXED.def") == "patch"
        assert mount.archive("Def/Mixed.def") == "pak009.pk4"
        with pytest.raises(FileNotFoundError):
            mount.read("../missing")


def test_numbered_takes_and_frame_cues():
    text = read.uncomment('''
    /* model test { mesh old } */
    model test {
        offset ( 1 -2.5 3 )
        mesh a.md5mesh
        // anim fire1 unused
        anim fire1 "mode/A.md5anim" {
            frame 1 sound_weapon fire
            frame 4 sound_voice pump
        }
        anim fire2 alt.md5anim
        anim fire_begin begin.md5anim
    }
    ''')
    model = read.model(dict(read.blocks(text, "model"))["test"])
    assert model.offset == (1, -2.5, 3)
    assert [a.path for a in model.takes("fire")] == ["mode/a.md5anim", "alt.md5anim"]
    assert model.first("fire").sounds() == [(0, "fire"), (3, "pump")]
    assert read.defines("#define GAP .125 // seconds\n#define HIDDEN (4 * 5)") == {"GAP": .125}


def test_inherit_checks_cycles_and_prefers_child():
    data = read.entities('entityDef a {"damage" "5" "radius" "20"}\nentityDef b {"inherit" "A" "damage" "9"}')
    assert data["b"] == {"damage": "9", "radius": "20", "inherit": "A"}
    with pytest.raises(ValueError, match="Cyclic"):
        read.entities('entityDef a {"inherit" "b"}\nentityDef b {"inherit" "a"}')


def test_pack_identity():
    spec = package.build_target("doom3-weapons")
    assert sources.source(spec.source_game) is SOURCE
    assert len(spec.packages) == 15
    assert len({family.extended_family_value(p.target["tile"]) for p in spec.packages}) == 15
    assert all(p.kind == "weapon" and p.target["mod"] == spec.id for p in spec.packages)


def mounted():
    try:
        return SOURCE.locate()
    except sources.SourceError as exc:
        pytest.skip(str(exc))


@pytest.mark.mounted
def test_retail_single_player_numbers():
    with read.Mount(mounted()) as mount:
        for name, interval, clip, maximum, damage, shots in [
            ("pistol", 400, 12, 360, 14, 1), ("machinegun", 100, 60, 600, 9, 1),
            ("shotgun", 1333, 8, 320, 14, 13), ("chaingun", 112, 60, 600, 20, 1),
            ("rocketlauncher", 1000, 5, 96, 170, 1), ("plasmagun", 125, 50, 500, 16, 1),
        ]:
            w = read.weapon(mount, "weapon_" + name)
            assert (w.interval_ms(0), w.clip, w.maximum) == (interval, clip, maximum)
            assert (int(w.damage["damage"]), w.constants["NUMPROJECTILES"]) == (damage, shots)
        assert read.weapon(mount, "weapon_shotgun").constants["RELOADRATE"] == 2
        assert read.weapon(mount, "weapon_bfg").constants["SHORTFUSE"] == .5
        assert read.weapon(mount, "weapon_handgrenade").constants["FUSE"] == 3
        assert read.weapon(mount, "weapon_soulcube").fields["ammorequired"] == "5"


@pytest.mark.mounted
@pytest.mark.slow
def test_isolated_rebuild_and_tamper_detection():
    mounted()
    if not sdk_lua() or not paths.lua_host().is_file():
        pytest.skip("Build the Lua test host and select the Snapmap+ SDK.")
    pkg = package.load("doom3-shotgun")
    with paths.work_directory() as work:
        folder = work / pkg.id
        salt = SOURCE.emit_full(pkg, folder)
        original = emit.manifest(folder)
        assert SOURCE.emit_full(pkg, folder) == salt
        assert emit.manifest(folder) == original
        report = json.loads(folder.with_suffix(".emit.json").read_text())
        assert report["members"][pkg.id]["pellets"] == 13
        assert all("waw" not in path for path in original)
        with read.Mount(mounted()) as mount:
            w = models.frame_view(mount, read.weapon(mount, "weapon_shotgun"))
            assert report["members"][pkg.id]["damage"] == 42
            assert w.view.offset[0] > 0
            assert "images/d3_crosshaircenter.bimage" in original
            result = poses.compare(mount, w, folder / "meshes/d3_shotgun", folder / "animations/d3_shotgun",
                                   report["members"][pkg.id]["states"])
            assert result["frames"] == 225 and result["clips"] == 9
            assert 0 < result["max_error"] < poses.ERROR_LIMIT
        bad = Path("animations/d3_shotgun/shoot.bmd6anim")
        (folder / bad).write_bytes(b"broken")
        result = verify.verify(SOURCE, pkg, folder)
        assert not result["ok"] and any(bad.as_posix() in line for line in result["findings"])


@pytest.mark.mounted
def test_plasmagun_motion_vector_shader_and_leveled_aim_pose(tmp_path):
    with read.Mount(mounted()) as mount:
        from mounts.doom3.doom3 import material, md5

        refs, _ = material.write_materials(
            mount, {"models/weapons/plasmagun/plasmagun"}, tmp_path, "d3pls000"
        )
        cut_decl = (tmp_path / (refs["models/weapons/plasmagun/plasmagun"] + ".decl")).read_text(encoding="ascii")
        opaque_decl = (
            tmp_path / (material.opaque_ref(refs["models/weapons/plasmagun/plasmagun"]) + ".decl")
        ).read_text(encoding="ascii")
        assert "zprepassprogram\tzprepassinvis" in opaque_decl
        assert "zprepassprogram\tshadownonvmtr" in cut_decl

        w = models.frame_view(mount, read.weapon(mount, "weapon_plasmagun"))
        rig = md5.read_mesh(mount.text(w.view.mesh))
        body_surf = next(s for s in rig.surfaces if s.material == "models/weapons/plasmagun/plasmagun")
        split = material.split_cutout_surface(mount, body_surf)
        assert split is not None
        assert len(split[0]) == 1021 and len(split[1]) == 36
        bi = rig.joints.index("barrel")
        idle_m = models.view_anim(mount, w.view, rig, w.view.first("idle").path)
        raise_m = models.view_anim(mount, w.view, rig, w.view.first("raise").path)
        fire_m = models.view_anim(mount, w.view, rig, w.view.first("fire").path)
        r_idle, p_idle = md5._model_pose(rig.parents, idle_m.rotations[0], idle_m.positions[0])
        r_raise, p_raise = md5._model_pose(rig.parents, raise_m.rotations[-1], raise_m.positions[-1])
        r_fire, _ = md5._model_pose(rig.parents, fire_m.rotations[-1], fire_m.positions[-1])
        fwd_idle = md5.quat_matrix(r_idle[bi])[:, 0]
        fwd_raise = md5.quat_matrix(r_raise[bi])[:, 0]
        fwd_fire = md5.quat_matrix(r_fire[bi])[:, 0]
        assert fwd_idle[0] > 0.999 and abs(fwd_idle[2]) < 0.01
        assert float(fwd_idle @ fwd_raise) > 0.9999
        assert float(fwd_idle @ fwd_fire) > 0.9999
        assert pytest.approx(p_idle[bi], abs=0.05) == p_raise[bi]
