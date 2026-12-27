"""doomforge/eternal/lua/eternal_sync.lua (the helper body's copyTargetGore and ragdoll joint breaks) through its offline
Lua test (tests/test_eternal_sync.lua), and the scripts folder carrying it. Needs the Lua 5.4 host (built by
doomforge/tools/luahost/build.ps1); skips without it."""
from __future__ import annotations

import subprocess

import pytest

from mounts.doom_eternal.eternal.rules.brain import scripts as ts
from mounts.doom_eternal.eternal.rules.brain.tests.test_doomforge_scripting_fsm_lua import LUA_DIR, _lua


def test_eternal_sync_lua_rules():
    lua_exe = _lua()
    if not lua_exe:
        pytest.skip("no Lua 5.4 interpreter")
    r = subprocess.run([lua_exe, "tests/test_eternal_sync.lua"], cwd=LUA_DIR, capture_output=True, text=True,
                       timeout=60)
    assert r.returncode == 0, r.stdout[-4000:] + r.stderr
    assert " 0 failed" in r.stdout


def test_the_eternal_library_ships_the_sync_module():
    assert "eternal_sync.lua" in ts.ETERNAL and (LUA_DIR / "eternal_sync.lua").is_file()
