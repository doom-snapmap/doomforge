"""Exercise the mounted visor through the callback interface used by Player HUD."""
import os
from pathlib import Path
import subprocess

import pytest

from mounts.sdk.core import paths, sources
from mounts.doom3.doom3 import hud, material, read
from mounts.doom3.doom3.source import SOURCE
from mounts.sdk.local_paths import sdk_lua


@pytest.fixture(scope="module")
def pack(tmp_path_factory):
    try:
        root = SOURCE.locate()
    except sources.SourceError as exc:
        pytest.skip(str(exc))
    if not (root / "d3xp/pak000.pk4").is_file():
        pytest.skip("Requires Resurrection of Evil")
    folder = tmp_path_factory.mktemp("hud")
    with read.Mount(root) as base, read.Mount(root, "d3xp") as mount:
        layers = material.write_cursor(base, folder, composite=True)
        meta = hud.emit_theme(mount, folder, layers, {"d3_pistol": "weapon_pistol", "d3_soulcube": "weapon_soulcube"})
    assert {row["id"] for row in meta["fonts"]} == {"d3_default", "d3_bank", "d3_micro", "d3_an"}
    assert meta["crosshairs"][0]["id"] == "doom3_combat"
    assert (folder / (meta["crosshairs"][0]["material"] + ".decl")).is_file()
    assert meta["player_huds"][0]["script"] == "scripts/huds/doom3_visor.lua"
    return folder


@pytest.mark.mounted
@pytest.mark.parametrize("slot", ["vitals", "weapon", "abilities", "crosshair", "objectives",
                                  "poi", "match", "comms", "events"])
def test_visor_slot(pack, slot):
    lua = Path(os.environ.get("DOOMFORGE_LUA") or paths.lua_host())
    if not lua.is_file():
        pytest.skip("Build the Lua 5.4 test host")
    subprocess.run([lua, Path(__file__).with_name("visor.lua"), slot], check=True, cwd=pack)


@pytest.mark.mounted
def test_visor_paints_peer_weapon_from_another_mod(pack):
    sdk = sdk_lua()
    if not sdk or "function M.publish_weapon" not in (sdk / "hud.lua").read_text(encoding="utf-8"):
        pytest.skip("Requires the Player HUD SDK")
    lua = Path(os.environ.get("DOOMFORGE_LUA") or paths.lua_host())
    if not lua.is_file():
        pytest.skip("Build the Lua 5.4 test host")
    test = Path(__file__).with_name("visor_sdk.lua")
    subprocess.run([lua, test, sdk / "hud.lua", test.parents[2] / "codwaw"], check=True, cwd=pack)
