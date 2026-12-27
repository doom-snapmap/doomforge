"""Exercise the remote display without granting it the server's inventory API."""
import os
from pathlib import Path
import subprocess

import pytest

from mounts.sdk.core.paths import lua_host
from mounts.sdk.local_paths import sdk_lua


def test_peer_magazine_display_handles_holster_retry_and_death():
    directory = Path(__file__).resolve().parent
    default = lua_host()
    lua = Path(os.environ.get("DOOMFORGE_LUA", default))
    if not lua.is_file():
        pytest.skip("Lua 5.4 is unavailable")
    sdk = sdk_lua()
    if not sdk:
        pytest.skip("Select the Snapmap+ SDK")
    subprocess.run([lua, directory / "peer_hud.lua", directory.parent / "weapon.lua", Path(sdk) / "hud.lua"],
                   check=True)
