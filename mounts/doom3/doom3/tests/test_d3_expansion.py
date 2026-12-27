"""Independent controls for the expansion mount, pickups and player powers."""
import os
from pathlib import Path
import subprocess
from zipfile import ZipFile

import pytest

from mounts.sdk.core import paths, sources
from mounts.doom3.doom3 import bfg, emit, read, static_mesh
from mounts.doom3.doom3.source import SOURCE
from mounts.sdk.local_paths import resolve_local_path, sdk_lua


def test_expansion_overrides_last_base_patch(tmp_path):
    for directory, number in (("base", 9), ("d3xp", 0), ("d3xp", 1)):
        folder = tmp_path / directory
        folder.mkdir(exist_ok=True)
        with ZipFile(folder / f"pak{number:03d}.pk4", "w") as pak:
            pak.writestr("DEF/mixed.def", str(number))
            pak.writestr(f"def/{directory}.def", directory)
    with read.Mount(tmp_path) as base, read.Mount(tmp_path, "d3xp") as xp:
        assert base.text("def/mixed.def") == "9"
        assert xp.text("def/Mixed.def") == "1"
        assert xp.archive("def/mixed.def") == "d3xp/pak001.pk4"
        assert xp.archive("def/base.def") == "pak009.pk4"
        assert "def/d3xp.def" not in base.names
    for invalid in ("../base", "absent"):
        with pytest.raises(sources.SourceError):
            read.Mount(tmp_path, invalid)


def test_ase_uv_seam_and_winding():
    text = r'''
*MATERIAL 7 { *BITMAP "C:\base\models\metal.tga" }
*GEOMOBJECT {
*MATERIAL_REF 7
*MESH_NUMVERTEX 4 *MESH_NUMTVERTEX 5 *MESH_NUMFACES 2 *MESH_NUMTVFACES 2
*MESH_VERTEX 0 0 0 0
*MESH_VERTEX 1 1 0 0
*MESH_VERTEX 2 1 1 0
*MESH_VERTEX 3 0 1 0
*MESH_FACE 0: A: 0 B: 1 C: 2
*MESH_FACE 1: A: 0 B: 2 C: 3
*MESH_TVERT 0 0 0 0
*MESH_TVERT 1 1 0 0
*MESH_TVERT 2 1 1 0
*MESH_TVERT 3 0 1 0
*MESH_TVERT 4 .5 .5 0
*MESH_TFACE 0 0 1 2
*MESH_TFACE 1 4 2 3
}'''
    mesh, = static_mesh.ase(text)
    assert mesh.material == "models/metal"
    assert mesh.indices.tolist() == [[0, 1, 2], [3, 4, 1]]
    assert mesh.positions[0].tolist() == mesh.positions[3].tolist()
    assert mesh.uvs[[0, 3]].tolist() == [[0, 1], [.5, .5]]
    for bad in (text.replace("4 2 3", "9 2 3"), text.replace("TVERT 4", "TVERT 0"),
                text.replace("NUMVERTEX 4", "NUMVERTEX 3")):
        with pytest.raises(ValueError):
            static_mesh.ase(bad)


@pytest.mark.mounted
def test_roe_retail_models_and_recipes():
    try:
        root = SOURCE.locate()
    except sources.SourceError as exc:
        pytest.skip(str(exc))
    if not (root / "d3xp/pak000.pk4").exists():
        pytest.skip("Requires Resurrection of Evil")
    with read.Mount(root, "d3xp") as mount:
        gun, grab, heart = [read.weapon(mount, "weapon_" + name)
                            for name in ("shotgun_double", "grabber", "bloodstone_passive")]
        assert (gun.clip, gun.pickup, gun.maximum, gun.interval_ms(0)) == (2, 8, 320, 2200)
        assert int(gun.damage["damage"]) == 16
        recipe = emit._recipe(gun, "gun", {})
        assert [recipe[k] for k in ("shells", "count", "center", "center_x", "center_y",
                                     "outer_x", "outer_y")] == [2, 20, 8, 5, 10, 22, 15]
        for weapon, count in ((gun, 1261), (grab, 598)):
            assert sum(len(s.indices) for s in static_mesh.pickup(mount, weapon)) == count
        grabber = emit._recipe(grab, "grab", {})
        assert grabber["damage_impfireball_catch"] == 450
        assert [grabber[f"beep{i}"] for i in range(1, 5)] == [1.5, 2.25, 2.5, 2.75]
        powers = emit._recipe(heart, "heart", {})
        assert (powers["souls"], powers["duration"], powers["scale"]) == (3, 15, .25)


@pytest.mark.mounted
def test_lost_mission_inventory():
    try:
        root = Path(resolve_local_path("DOOM3_BFG_INSTALL")) / "base"
    except RuntimeError as exc:
        pytest.skip(str(exc))
    if not (root / "_common.resources").is_file():
        pytest.skip("Requires BFG Edition")
    names = set(bfg.weapon_inventory(root / "_common.resources"))
    regular = "bfg chaingun chainsaw fists flashlight handgrenade machinegun pistol plasmagun rocketlauncher shotgun soulcube"
    xp = "bloodstone_passive bloodstone_active1 bloodstone_active2 bloodstone_active3 grabber shotgun_double"
    assert names == {"weapon_" + s for s in (regular + " " + xp + " pda flashlight_new").split()}
    missions = list(root.rglob("le_*.resources"))
    assert len(missions) == 8
    assert all(not bfg.weapon_inventory(m) for m in missions)


def test_expansion_runtime():
    if not paths.lua_host().is_file():
        pytest.skip("Build the Lua test host")
    here = Path(__file__).parent
    sdk = sdk_lua()
    if not sdk:
        pytest.skip("Requires the Snapmap+ Lua SDK")
    subprocess.run([paths.lua_host(), here / "roe_test.lua", here.parent / "roe.lua"], check=True,
                   env={**os.environ, "SNAPMAP_SDK_LUA": str(sdk)})
