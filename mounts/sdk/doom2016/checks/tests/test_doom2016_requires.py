"""mounts.sdk.doom2016.checks.requires: a demon's entries under the product's require (R-UC1). Needs the Lua 5.4 host
(DOOMFORGE_LUA or $DOOMFORGE_HOME/tools/lua/lua54.exe, built by doomforge/tools/luahost/build.ps1); skips without."""

from __future__ import annotations

import os
from pathlib import Path

import pytest

from mounts.sdk.core import paths as P
from mounts.sdk.doom2016.checks import requires as RQ

LUA = next((c for c in (os.environ.get("DOOMFORGE_LUA"), str(P.lua_host())) if c and Path(c).is_file()), None)
pytestmark = pytest.mark.skipif(LUA is None, reason="no Lua 5.4 host")


def _mod(tmp_path: Path, files: dict[str, str]) -> tuple[Path, Path]:
    scripts, sdk = tmp_path / "scripts", tmp_path / "sdk"
    for rel, text in files.items():
        f = scripts / rel
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_text(text, encoding="utf-8")
    sdk.mkdir()
    (sdk / "enemy.lua").write_text("return { bind = function(def, b) on.spawn(def, function() end) return b end }\n",
                                       encoding="utf-8")
    return scripts, sdk


ENTRY = ('api = 1\nrequire("enemy").bind("ai/demon/a", require("a_brain"))\n'
         'local has_sync, sync = pcall(require, "a_sync")\nlocal has_extra = pcall(require, "a_extra")\n')
BRAIN = 'local spec = { gore = "a_gore" }\nlocal ok, gore = pcall(require, spec.gore)\nreturn spec\n'


def test_every_generated_table_loaded_and_an_optional_miss_is_silent(tmp_path):
    scripts, sdk = _mod(tmp_path, {"a.lua": ENTRY, "lib/a_brain.lua": BRAIN, "lib/a_gore.lua": "return {}\n",
                                   "lib/a_sync.lua": "return {}\n"})
    row = RQ.check(LUA, scripts, sdk, ["a"], {"gore": "a_gore", "sync": "a_sync"})
    assert row["findings"] == []
    assert row["optional_absent"] == ["a_extra"]
    loaded = row["traces"][0]["loaded"]
    assert loaded["enemy"] == "sdk" and loaded["a_gore"] == "mod" and loaded["a_sync"] == "mod"


def test_a_table_generated_under_another_name_than_the_pcall_asks_for(tmp_path):
    # the Soldier's fault: the table emitted as <package>_sync, the entry asking for <brain>_sync
    scripts, sdk = _mod(tmp_path, {"a.lua": ENTRY, "lib/a_brain.lua": BRAIN, "lib/a_gore.lua": "return {}\n",
                                   "lib/a_blaster_sync.lua": "return {}\n"})
    row = RQ.check(LUA, scripts, sdk, ["a"], {"gore": "a_gore", "sync": "a_blaster_sync"})
    assert len(row["findings"]) == 1 and "a_blaster_sync" in row["findings"][0] and "a_sync" in row["findings"][0]
    assert row["optional_absent"] == []


def test_a_carried_module_no_entry_of_the_folder_loads(tmp_path):
    # a module another member's entry loads is live; one nothing loads is dead data
    scripts, sdk = _mod(tmp_path, {"a.lua": ENTRY, "lib/a_brain.lua": BRAIN, "lib/a_gore.lua": "return {}\n",
                                   "lib/a_sync.lua": "return {}\n", "lib/a_positioning_extra.lua": "return {}\n",
                                   "b.lua": 'api = 1\nlocal s = require("b_brain")\n', "lib/b_brain.lua": "return {}\n"})
    row = RQ.check(LUA, scripts, sdk, ["a"], {"gore": "a_gore", "sync": "a_sync"})
    assert row["others"] == ["b"]
    assert row["dead"] == ["a_positioning_extra"]
    assert row["findings"] == ["scripts/lib/a_positioning_extra.lua is carried and no entry script of the folder loads it"]


def test_a_direct_require_that_finds_nothing(tmp_path):
    scripts, sdk = _mod(tmp_path, {"a.lua": 'api = 1\nlocal spec = { graph = "a_graph" }\nlocal g = require(spec.graph)\n'})
    row = RQ.check(LUA, scripts, sdk, ["a"], {})
    assert row["findings"] == ["a.lua requires a_graph, which is not in scripts/lib/ or the SDK"]
    assert row["traces"][0]["missing"] == {"a_graph": "direct"}


@pytest.mark.parametrize("body,failure", [("return {}", None), (None, "requires brain"), ('error("broken brain")', "broken brain")])
def test_ordinary_and_enemy_scoped_registrations_preserve_the_next_require(tmp_path, body, failure):
    entry = '''local function on_spawn() error("callback executed during registration") end
on.spawn("ai/helper", on_spawn)
local scoped = on.enemy("ai/example")
scoped.spawn("ai/example", on_spawn)
require("brain")
'''
    files = {"main.lua": entry}
    if body is not None:
        files["lib/brain.lua"] = body
    scripts, sdk = _mod(tmp_path, files)
    result = RQ.check(LUA, scripts, sdk, ["main"], {})
    if failure:
        assert any(failure in finding for finding in result["findings"])
    else:
        assert result["findings"] == []
        assert result["traces"][0]["loaded"] == {"brain": "mod"}
